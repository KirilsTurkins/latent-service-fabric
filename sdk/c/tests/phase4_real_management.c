/* Separate signed-node exercise. All cursor and receipt copies outlive their callbacks. */
#include <latent/transaction_client.h>
#include <assert.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *field(const char *name) {
    const char *s = getenv(name);
    if (!s || !*s) { fprintf(stderr, "missing live field %s\n", name); exit(2); }
    return s;
}
static latent_string str(const char *s) { return (latent_string){s, strlen(s)}; }
static bool matches(latent_string got, const char *s) {
    return got.length == strlen(s) && !memcmp(got.data, s, got.length);
}
static uint64_t number(const char *name) {
    const char *s = field(name);
    char *end = NULL;
    errno = 0;
    uintmax_t value = strtoumax(s, &end, 10);
    assert(*s >= '0' && *s <= '9' && *end == '\0' && errno == 0 && value <= UINT64_MAX);
    return (uint64_t)value;
}

typedef struct probe {
    latent_transport *owner;
    const latent_transaction_client_vtable *api;
    unsigned completed;
    bool settled;
    bool stale;
    unsigned char cursor[4096];
    size_t cursor_size;
    latent_transaction_effect_disposition last;
    latent_transaction_dispatcher_generation before;
    char receipt[257];
} probe;

static void finish(probe *p, latent_profile_call *call) {
    if (!call) {
        /* A rejected profile completes inline and returns no local handle. */
        assert(p->stale && p->completed == 1);
        return;
    }
    for (unsigned step = 0; p->completed == 0 && step < 1000; ++step)
        assert(latent_transport_poll(p->owner, 10));
    assert(p->completed == 1);
    p->api->release_call(call);
}

#define RUN(p, method, request, callback) do { \
    (p)->completed = 0; \
    finish(p, (p)->api->method(latent_transport_transaction((p)->owner), \
        &(request), NULL, callback, p)); \
} while (0)
#define RECEIVE(name, method) static void name(const latent_transaction_##method##_result *r, \
    const latent_transaction_client_failure *failure, void *context)

static void command(const latent_transaction_command_inspection *row) {
    assert(matches(row->command_id, field("LSF_401_ORIGINAL_ID")));
    assert(matches(row->attempt_id, field("LSF_401_ORIGINAL_ATTEMPT")));
    assert(row->outcome == LATENT_TRANSACTION_COMMAND_OUTCOME_COMMITTED && row->has_commit);
    assert(matches(row->commit.receipt_id, field("LSF_401_ORIGINAL_RECEIPT")));
}
RECEIVE(committed, lookup_commit) {
    probe *p = context;
    assert(!failure && r && r->value.has_command);
    command(&r->value.command);
    p->completed++;
}
RECEIVE(cancelled, cancel_command) {
    probe *p = context;
    assert(!failure && r && r->value.has_command);
    assert(r->value.disposition == LATENT_TRANSACTION_COMMAND_CANCEL_DISPOSITION_ALREADY_COMMITTED);
    command(&r->value.command);
    p->completed++;
}
RECEIVE(denied, inspect_dispatcher) {
    probe *p = context;
    assert(!r && failure && failure->transport.has_grpc_status && failure->transport.grpc_status == 7);
    p->completed++;
}
static void link_effect(const latent_transaction_effect_receipt *row) {
    assert(matches(row->command_id, field("LSF_401_ORIGINAL_ID")));
    assert(matches(row->command_attempt_id, field("LSF_401_ORIGINAL_ATTEMPT")));
    assert(matches(row->effect_id, field("LSF_401_ORIGINAL_EFFECT")));
}
RECEIVE(observed, get_effect) {
    probe *p = context;
    assert(!failure && r && r->value.has_effect);
    const latent_transaction_effect_receipt *row = &r->value.effect;
    link_effect(row);
    assert(row->has_provider_receipt == p->settled);
    assert(row->disposition == (p->settled ? LATENT_TRANSACTION_EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED
                                          : LATENT_TRANSACTION_EFFECT_DISPOSITION_PENDING));
    p->completed++;
}
RECEIVE(page, list_effect_history) {
    probe *p = context;
    assert(!failure && r && r->value.has_page);
    const latent_transaction_page_response *info = &r->value.page;
    assert(info->encoded_bytes && info->returned_count == r->value.receipts_count && info->returned_count <= 1);
    if (info->returned_count) {
        link_effect(r->value.receipts);
        p->last = r->value.receipts->disposition;
    }
    p->cursor_size = 0;
    if (info->has_next_cursor) {
        assert(info->next_cursor.length > 0 && info->next_cursor.length <= sizeof p->cursor);
        p->cursor_size = info->next_cursor.length;
        memcpy(p->cursor, info->next_cursor.data, p->cursor_size);
    }
    p->completed++;
}

static latent_transaction_inspect_dispatcher_request dispatcher(void) {
    return (latent_transaction_inspect_dispatcher_request){
        .has_profile = true, .profile = latent_transaction_current_profile(),
        .scope = LATENT_TRANSACTION_DISPATCHER_SCOPE_NODE};
}

static void inspect(probe *p, latent_transaction_inspect_namespace_request target) {
    latent_transaction_command_selector key = {.has_namespace = true, .namespace = target.namespace,
        .operation = str("update"), .client_key = str(field("LSF_401_COMMAND_KEY"))};
    if (!p->settled) {
        latent_transaction_lookup_commit_request lookup = {
            .has_profile = true, .profile = target.profile, .has_command = true, .command = key,
            .receipt_id = str(field("LSF_401_ORIGINAL_RECEIPT")),
            .has_authorization_publication = true, .authorization_publication = target.authorization_publication};
        RUN(p, lookup_commit, lookup, committed);
        latent_transaction_cancel_command_request cancel = {
            .has_command = true, .command = {.has_profile = true, .profile = target.profile,
                .has_command = true, .command = key, .has_authorization_publication = true,
                .authorization_publication = target.authorization_publication,
                .has_attempt_id = true, .attempt_id = str(field("LSF_401_ORIGINAL_ATTEMPT"))},
            .reason = str("external-observed-commit")};
        RUN(p, cancel_command, cancel, cancelled);
        latent_transaction_inspect_dispatcher_request state = dispatcher();
        RUN(p, inspect_dispatcher, state, denied);
    }
    latent_transaction_get_effect_request effect = {
        .has_profile = true, .profile = target.profile, .has_command = true, .command = key,
        .effect_id = str(field("LSF_401_ORIGINAL_EFFECT")),
        .has_authorization_publication = true, .authorization_publication = target.authorization_publication};
    RUN(p, get_effect, effect, observed);
    for (unsigned i = 0; i < 8; ++i) {
        latent_transaction_list_effect_history_request history = {
            .has_effect = true, .effect = effect, .has_page = true, .page = {.limit = 1}};
        if (p->cursor_size) {
            history.page.has_cursor = true;
            history.page.cursor = (latent_bytes){p->cursor, p->cursor_size};
        }
        RUN(p, list_effect_history, history, page);
        if (!p->cursor_size) {
            assert(p->last == (p->settled ? LATENT_TRANSACTION_EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED : 0));
            return;
        }
    }
    assert(!"effect history did not terminate");
}

RECEIVE(space, inspect_namespace) {
    probe *p = context;
    assert(!failure && r && r->value.has_namespace && r->value.namespace.command_count == 19);
    assert(r->value.namespace.pending_effect_count == 7);
    p->completed++;
}
RECEIVE(status, inspect_dispatcher) {
    probe *p = context;
    assert(!failure && r && r->value.has_dispatcher && r->value.has_audit_ack);
    const latent_transaction_dispatcher_snapshot *row = &r->value.dispatcher;
    assert(row->paused && row->pending_effects == 7 && row->has_generation);
    assert(row->generation.owner_epoch == p->before.owner_epoch && row->generation.revision == p->before.revision);
    p->completed++;
}
static void receipt(const probe *p, const latent_transaction_dispatcher_operation_receipt *row) {
    assert(matches(row->operation_id, field("LSF_401_CONTROL_ID")));
    assert(row->action == LATENT_TRANSACTION_DISPATCHER_ACTION_PAUSE);
    assert(row->has_before_generation && row->has_after_generation);
    assert(row->before_generation.owner_epoch == p->before.owner_epoch && row->before_generation.revision == p->before.revision);
    assert(row->after_generation.owner_epoch == p->before.owner_epoch && row->after_generation.revision == p->before.revision + 1);
}
RECEIVE(paused, control_dispatcher) {
    probe *p = context;
    if (p->stale) {
        assert(!r && failure && failure->transport.category == LATENT_PROFILE_FAILURE_CATEGORY_INVALID_REQUEST);
    } else {
        assert(!failure && r && r->value.has_receipt && r->value.paused && r->value.has_audit_ack);
        assert(!r->value.replayed && r->value.published);
        receipt(p, &r->value.receipt);
        latent_string id = r->value.receipt.receipt_id;
        assert(id.length && id.length < sizeof p->receipt);
        memcpy(p->receipt, id.data, id.length);
        p->receipt[id.length] = '\0';
    }
    p->completed++;
}
RECEIVE(recovered, get_dispatcher_operation) {
    probe *p = context;
    assert(!failure && r && r->value.has_receipt && r->value.has_audit_ack);
    receipt(p, &r->value.receipt);
    assert(matches(r->value.receipt.receipt_id, p->receipt));
    p->completed++;
}

static void manage(probe *p, latent_transaction_inspect_namespace_request target) {
    p->before.owner_epoch = number("LSF_401_OWNER_EPOCH");
    p->before.revision = number("LSF_401_REVISION");
    assert(p->before.revision < UINT64_MAX);
    RUN(p, inspect_namespace, target, space);
    latent_transaction_inspect_dispatcher_request read = dispatcher();
    RUN(p, inspect_dispatcher, read, status);
    latent_transaction_control_dispatcher_request request = {
        .has_profile = true, .profile = target.profile, .scope = read.scope,
        .action = LATENT_TRANSACTION_DISPATCHER_ACTION_PAUSE,
        .operation_id = str(field("LSF_401_CONTROL_ID")),
        .has_expected_generation = true, .expected_generation = p->before};
    latent_transaction_control_dispatcher_request wrong = request;
    wrong.profile.profile = str("lsf-transaction-invalid");
    p->stale = true;
    RUN(p, control_dispatcher, wrong, paused);
    p->stale = false;
    RUN(p, control_dispatcher, request, paused);
    latent_transaction_get_dispatcher_operation_request original = {.has_original = true, .original = request};
    RUN(p, get_dispatcher_operation, original, recovered);
}

int main(void) {
    char url[300];
    int written = snprintf(url, sizeof url, "http://%s", field("LSF_401_ENDPOINT"));
    assert(written > 0 && (size_t)written < sizeof url);
    const char *token = field("LSF_401_TOKEN"), *mode = field("LSF_401_MODE");
    latent_transport_config config = latent_transport_defaults();
    config.endpoint = str(url);
    config.tenant = str(field("LSF_401_TENANT"));
    config.bearer_token = (latent_bytes){(const uint8_t *)token, strlen(token)};
    probe p = {.api = latent_transport_transaction_vtable()};
    assert(latent_transport_create(&config, &p.owner, NULL));
    latent_transaction_inspect_namespace_request target = {
        .has_profile = true, .profile = latent_transaction_current_profile(), .has_namespace = true,
        .namespace = {config.tenant, str(field("LSF_401_NAMESPACE")), str(field("LSF_401_INCARNATION"))},
        .has_authorization_publication = true,
        .authorization_publication = {.id = str(field("LSF_401_PUBLICATION")), .tenant = config.tenant}};
    if (!strcmp(mode, "management")) manage(&p, target);
    else {
        p.settled = !strcmp(mode, "settled");
        assert(p.settled || !strcmp(mode, "pending"));
        inspect(&p, target);
    }
    assert(latent_transport_shutdown(p.owner, 1000));
    latent_transport_usage usage = latent_transport_get_usage(p.owner);
    assert(usage.stopped && !usage.sockets && !usage.sessions && !usage.http2_bytes
           && !usage.retained_calls && !usage.callbacks_pending && !usage.in_flight && !usage.queued);
    assert(latent_transport_destroy(p.owner));
    puts(!strcmp(mode, "management") ? "GUARDED_PAUSE_RECOVERED" :
        (p.settled ? "EFFECT_HISTORY_ACKNOWLEDGED" : "ORIGINAL_EFFECT_PENDING"));
    return 0;
}
