/* Explicit caller-scope refusal on a provisioned node. */
#include <latent/transaction_client.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *required(const char *name) {
    const char *value = getenv(name);
    if (value == NULL || *value == '\0') { fprintf(stderr, "missing live fixture field: %s\n", name); exit(2); }
    return value;
}
static latent_string str(const char *value) { return (latent_string){value, strlen(value)}; }
typedef struct observation { unsigned calls; } observation;
static void received(const latent_transaction_lookup_command_result *result,
        const latent_transaction_client_failure *failure, void *context) {
    observation *out = context;
    assert(out->calls++ == 0);
    const char *expected = getenv("LSF_401_ORIGINAL_ID");
    if (expected != NULL) {
        assert(result != NULL && result->value.has_command && failure == NULL);
        const latent_transaction_command_inspection *c = &result->value.command;
        const char *attempt = required("LSF_401_ORIGINAL_ATTEMPT");
        const bool committed = getenv("LSF_401_ORIGINAL_RECEIPT") != NULL;
        assert(c->metadata_durable && c->has_retention && c->retention.payload_available);
        assert(c->command_id.length == strlen(expected) && !memcmp(c->command_id.data, expected, strlen(expected)));
        assert(c->attempt_id.length == strlen(attempt) && !memcmp(c->attempt_id.data, attempt, strlen(attempt)));
        assert(c->application_state_committed == committed && c->has_commit == committed && c->has_business_rejection != committed);
        return;
    }
    assert(result == NULL && failure != NULL);
    assert(failure->transport.has_grpc_status && failure->transport.grpc_status == 7 && !failure->observed.has_command);
}
int main(void) {
    const char *endpoint = required("LSF_401_ENDPOINT"), *tenant = required("LSF_401_TENANT"), *token = required("LSF_401_SCOPE_TOKEN");
    char url[300]; int written = snprintf(url, sizeof(url), "http://%s", endpoint);
    assert(written > 0 && (size_t)written < sizeof(url));
    latent_transport_config config = latent_transport_defaults();
    config.endpoint = str(url); config.tenant = str(tenant); config.bearer_token = (latent_bytes){(const uint8_t *)token, strlen(token)};
    latent_transport *owner = NULL; assert(latent_transport_create(&config, &owner, NULL));
    const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
    const char *operation = getenv("LSF_401_OPERATION"), *entity = getenv("LSF_401_ENTITY");
    latent_transaction_lookup_command_request request = {.has_profile = true, .profile = latent_transaction_current_profile(),
        .has_command = true, .command = {.has_namespace = true, .namespace = {str(tenant), str(required("LSF_401_NAMESPACE")), str(required("LSF_401_INCARNATION"))},
        .operation = str(operation != NULL ? operation : "update"), .has_entity = entity != NULL,
        .entity = entity != NULL ? str(entity) : (latent_string){0}, .client_key = str(required("LSF_401_COMMAND_KEY"))},
        .has_authorization_publication = true, .authorization_publication = {.id = str(required("LSF_401_PUBLICATION")), .tenant = str(tenant)}};
    const char *name = getenv("LSF_401_SCOPE_SELECTOR");
    if (name != NULL) {
        request.command.has_shared_recovery_scope = true;
        request.command.shared_recovery_scope = str(name);
    }
    observation out = {0};
    for (unsigned i = 0; i < 1; ++i) {
        latent_profile_call *call = api->lookup_command(latent_transport_transaction(owner), &request, NULL, received, &out);
        assert(call != NULL);
        for (unsigned step = 0; out.calls <= i && step < 1000; ++step) assert(latent_transport_poll(owner, 10));
        assert(out.calls == i + 1); api->release_call(call);
    }
    assert(latent_transport_shutdown(owner, 1000));
    latent_transport_usage usage = latent_transport_get_usage(owner);
    assert(usage.stopped && usage.sockets == 0 && usage.sessions == 0 && usage.http2_bytes == 0
        && usage.retained_calls == 0 && usage.callbacks_pending == 0 && usage.in_flight == 0 && usage.queued == 0);
    assert(latent_transport_destroy(owner)); puts(getenv("LSF_401_ORIGINAL_ID") ? "DELEGATED_RESULT_RECOVERED" : "SCOPE_REFUSED grpc=7");
    return 0;
}
