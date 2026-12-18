#include <latent/transaction_client.h>

#include <stdio.h>
#include <string.h>

#define TEXT(value) ((latent_string){value, sizeof(value) - 1u})
#define BYTES(value) ((latent_bytes){(const uint8_t *)value, sizeof(value) - 1u})

typedef struct observation {
    latent_string publication, command, attempt, incarnation;
    const char *stage;
    unsigned callbacks;
    bool ok, restored, expired;
    int32_t grpc_status;
    char receipt[257], effects[2][257];
    uint8_t version[8192];
    size_t version_length;
} observation;

static latent_string string(const char *text) {
    return (latent_string){text, strlen(text)};
}

static bool equal(latent_string left, latent_string right) {
    return left.length == right.length && (left.length == 0 || memcmp(left.data, right.data, left.length) == 0);
}

static bool copy_id(char output[257], latent_string id) {
    if (id.length == 0 || id.length > 256 || memchr(id.data, '\0', id.length) != NULL) return false;
    memcpy(output, id.data, id.length);
    output[id.length] = '\0';
    return true;
}

static bool expired_body(const latent_transaction_command_inspection *row) {
    const latent_transaction_linked_retention *window = &row->retention;
    if (!row->has_retention || window->payload_available || row->has_success || row->has_business_rejection
        || !window->has_payload_expires_at_unix_millis || !window->has_identity_expires_at_unix_millis
        || window->payload_expires_at_unix_millis >= window->identity_expires_at_unix_millis) return false;
    for (size_t i = 0; i < window->required_record_ids_count; ++i) {
        if (equal(window->required_record_ids[i], row->command_id)) return true;
    }
    return false;
}

// lsf-example-begin: recover-order-draft
static void committed(const latent_transaction_lookup_command_result *result,
                      const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    if (failure != NULL && failure->transport.has_grpc_status) out->grpc_status = failure->transport.grpc_status;
    if (failure != NULL || result == NULL || !result->value.has_command) return;
    const latent_transaction_command_inspection *row = &result->value.command;
    const latent_transaction_commit_receipt *receipt = &row->commit;
    if (row->outcome != LATENT_TRANSACTION_COMMAND_OUTCOME_COMMITTED || !row->metadata_durable
        || (out->expired && !expired_body(row))
        || !row->application_state_committed || !row->has_commit || !equal(row->command_id, out->command)
        || !equal(row->attempt_id, out->attempt) || receipt->effect_ids_count != 2
        || receipt->committed_version.length == 0 || receipt->committed_version.length > sizeof(out->version)
        || !copy_id(out->receipt, receipt->receipt_id)
        || !copy_id(out->effects[0], receipt->effect_ids[0]) || !copy_id(out->effects[1], receipt->effect_ids[1])) return;
    // The receipt's storage belongs to the callback. Keep only the bounded data used later.
    out->version_length = receipt->committed_version.length;
    memcpy(out->version, receipt->committed_version.data, out->version_length);
    out->ok = true;
}

static void exact_commit(const latent_transaction_lookup_commit_result *result,
                         const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    if (failure != NULL || result == NULL || !result->value.has_command) return;
    const latent_transaction_command_inspection *row = &result->value.command;
    const latent_transaction_commit_receipt *receipt = &row->commit;
    out->ok = row->has_commit && equal(receipt->receipt_id, string(out->receipt))
        && equal(receipt->command_id, out->command) && equal(receipt->attempt_id, out->attempt)
        && receipt->committed_version.length == out->version_length
        && memcmp(receipt->committed_version.data, out->version, out->version_length) == 0;
}

static void rejected(const latent_transaction_lookup_command_result *result,
                     const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    if (failure != NULL || result == NULL || !result->value.has_command) return;
    const latent_transaction_command_inspection *row = &result->value.command;
    out->ok = row->outcome == LATENT_TRANSACTION_COMMAND_OUTCOME_REJECTED && row->metadata_durable
        && (out->expired ? expired_body(row) : row->has_business_rejection)
        && !row->application_state_committed && !row->has_commit;
}

static void denied(const latent_transaction_lookup_command_result *result,
                   const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    out->ok = result == NULL && failure != NULL && failure->transport.has_grpc_status
        && failure->transport.grpc_status == 7 && !failure->observed.has_command;
}

static void effect_found(const latent_transaction_get_effect_result *result,
                         const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    if (failure != NULL || result == NULL || !result->value.has_effect) return;
    const latent_transaction_effect_receipt *effect = &result->value.effect;
    out->ok = result->metadata.identity.has_effect_id && equal(effect->effect_id, result->metadata.identity.effect_id)
        && (!out->expired || effect->disposition == LATENT_TRANSACTION_EFFECT_DISPOSITION_PENDING)
        && equal(effect->command_id, out->command) && equal(effect->command_attempt_id, out->attempt);
}
// lsf-example-end: recover-order-draft

static void fresh_view(const latent_transaction_query_result *result,
                       const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    if (failure != NULL && failure->transport.has_grpc_status) out->grpc_status = failure->transport.grpc_status;
    if (failure != NULL || result == NULL) return;
    const latent_transaction_query_response *read = &result->value;
    out->ok = read->has_view && read->view.has_namespace && equal(read->view.namespace.tenant, TEXT("examples"))
        && equal(read->view.namespace.namespace, TEXT("order-drafts-alice"))
        && equal(read->view.namespace.incarnation, out->incarnation) && read->view.version.length != 0
        && (!out->restored || read->view.version.length != out->version_length
            || memcmp(read->view.version.data, out->version, out->version_length) != 0)
        && read->has_source && equal(read->source.publication_id, out->publication)
        && read->has_invocation && read->invocation.has_success && read->invocation.success.payload.length != 0
        && !read->invocation.success.has_committed_state_version && read->invocation.success.effect_ids_count == 0;
}

static void restored_conflict(const latent_transaction_query_result *result,
                              const latent_transaction_client_failure *failure, void *data) {
    observation *out = data;
    ++out->callbacks;
    out->ok = result == NULL && failure != NULL && failure->transport.has_grpc_status
        && failure->transport.grpc_status == 10 && !failure->observed.has_command;
}

static bool wait_for(latent_transport *owner, latent_profile_call *call, observation *out) {
    const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
    for (unsigned poll = 0; call != NULL && !out->callbacks && poll < 600; ++poll) {
        if (!latent_transport_poll(owner, 10)) break;
    }
    if (call != NULL && !out->callbacks) {
        api->cancel_local(call);
        latent_transport_shutdown(owner, 1000);
    }
    api->release_call(call);
    bool ok = out->callbacks == 1 && out->ok;
    out->callbacks = 0;
    out->ok = false;
    return ok;
}

static bool run(latent_transport *owner, latent_transport *other, char **args, observation *out) {
    const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
    latent_transaction_client *client = latent_transport_transaction(owner);
    latent_transaction_namespace_selector scope = {TEXT("examples"), TEXT("order-drafts-alice"), out->incarnation};
    latent_transaction_transaction_profile profile = latent_transaction_current_profile();
    latent_profile_publication_ref publication = {.id = out->publication, .tenant = TEXT("examples")};
    latent_transaction_command_selector key = {
        .has_namespace = true, .namespace = scope, .operation = TEXT("edit"),
        .has_entity = true, .entity = TEXT("alice"), .client_key = string(args[4]),
    };
    latent_transaction_lookup_command_request lookup = {
        .has_profile = true, .profile = profile, .has_command = true, .command = key,
        .has_authorization_publication = true, .authorization_publication = publication,
    };
    out->stage = "original command";
    if (!wait_for(owner, api->lookup_command(client, &lookup, NULL, committed, out), out)) return false;
    latent_transaction_lookup_commit_request exact = {
        .has_profile = true, .profile = profile, .has_command = true, .command = key,
        .receipt_id = string(out->receipt), .has_authorization_publication = true, .authorization_publication = publication,
    };
    out->stage = "commit receipt";
    if (!wait_for(owner, api->lookup_commit(client, &exact, NULL, exact_commit, out), out)) return false;
    out->stage = "effect receipts";
    for (size_t index = 0; index < 2; ++index) {
        latent_transaction_get_effect_request request = {
            .has_profile = true, .profile = profile, .has_command = true, .command = key,
            .effect_id = string(out->effects[index]), .has_authorization_publication = true,
            .authorization_publication = publication,
        };
        if (!wait_for(owner, api->get_effect(client, &request, NULL, effect_found, out), out)) return false;
    }
    out->stage = "other subject";
    if (!wait_for(other, api->lookup_command(latent_transport_transaction(other), &lookup, NULL, denied, out), out)) return false;
    lookup.command.client_key = string(args[5]);
    out->stage = "business rejection";
    if (!wait_for(owner, api->lookup_command(client, &lookup, NULL, rejected, out), out)) return false;

    // lsf-example-begin: query-order-draft
    out->stage = "fresh query";
    char service[257];
    int service_length = snprintf(service, sizeof(service), "examples/%s", args[8]);
    if (service_length < 0 || (size_t)service_length >= sizeof(service)) return false;
    latent_transaction_query_request query = {
        .has_profile = true, .profile = profile, .has_namespace = true, .namespace = scope,
        .has_entity = true, .entity = TEXT("alice"), .has_minimum_view_version = true,
        .minimum_view_version = {out->version, out->version_length},
        .has_invocation = true, .invocation = {
            .has_target = true, .target = {
                .tenant = TEXT("examples"), .service = string(service), .contract = TEXT("examples:order-draft/api@1.0.0"),
                .function = TEXT("query"), .has_route = true, .route = string(args[8]),
            },
            .payload = BYTES("[\"alice\"]"), .media_type = TEXT("application/vnd.latent.wit-values.v1+json"),
            .has_budget = true, .budget = {
                .cpu_fuel = 1000000000, .memory_bytes = 67108864, .state_read_bytes = 1048576,
                .has_wall_time_limit_millis = true, .wall_time_limit_millis = 10000,
            },
        },
    };
    if (out->restored) {
        out->stage = "expected pre-restore minimum conflict";
        if (!wait_for(owner, api->query(client, &query, NULL, restored_conflict, out), out)) return false;
        query.has_minimum_view_version = false;
        query.minimum_view_version = (latent_bytes){0};
        out->stage = "view after restore";
    }
    return wait_for(owner, api->query(client, &query, NULL, fresh_view, out), out);
    // lsf-example-end: query-order-draft
}

static latent_transport *open_transport(const char *endpoint) {
    uint8_t token[256];
    size_t length = 0;
    int byte;
    while ((byte = getchar()) != EOF && byte != '\n') {
        if (byte < 33 || byte > 126 || length == sizeof(token)) return NULL;
        token[length++] = (uint8_t)byte;
    }
    if (!length || byte != '\n') return NULL;
    latent_transport_config settings = latent_transport_defaults();
    settings.endpoint = string(endpoint);
    settings.tenant = TEXT("examples");
    settings.bearer_token = (latent_bytes){token, length};
    settings.timeout_millis = 5000;
    latent_transport *owner = NULL;
    return latent_transport_create(&settings, &owner, NULL) ? owner : NULL;
}

static bool close_transport(latent_transport *owner) {
    if (owner == NULL) return true;
    bool stopped = latent_transport_shutdown(owner, 1000);
    return latent_transport_destroy(owner) && stopped;
}

int main(int argc, char **argv) {
    if (argc != 9 && !(argc == 10 && (strcmp(argv[9], "--verify-restored") == 0
                                   || strcmp(argv[9], "--verify-expired") == 0))) {
        fputs("Usage: order-draft-recovery ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]\n", stderr);
        return 2;
    }
    observation out = {
        .restored = argc == 10 && strcmp(argv[9], "--verify-restored") == 0,
        .expired = argc == 10 && strcmp(argv[9], "--verify-expired") == 0,
        .publication = string(argv[3]), .command = string(argv[6]),
        .attempt = string(argv[7]), .incarnation = string(argv[2]), .stage = "client configuration",
    };
    latent_transport *owner = open_transport(argv[1]);
    latent_transport *other = open_transport(argv[1]);
    bool observed = owner != NULL && other != NULL && run(owner, other, argv, &out);
    bool retired = close_transport(owner);
    if (!close_transport(other) || !retired || !observed) {
        fprintf(stderr, "Order Draft recovery failed at %s (gRPC status %d).\n",
                observed ? "client retirement" : out.stage, out.grpc_status);
        return 1;
    }
    puts("Recovered the original commit, effect receipts and rejection, denied another subject, and queried the current draft.");
    return 0;
}
