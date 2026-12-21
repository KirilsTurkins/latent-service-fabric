/* Signed installed clients. The application owns all callback storage through drain. */
#define _POSIX_C_SOURCE 200809L
#include <latent/transaction_client.h>
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#define TEXT(value) ((latent_string){value, sizeof(value) - 1u})

static latent_string text(const char *s) { return (latent_string){s, strlen(s)}; }
static bool equal(latent_bytes b, const char *s) {
    return b.data && b.length == strlen(s) && !memcmp(b.data, s, b.length);
}
static uint64_t now(void) {
    struct timespec time;
    if (clock_gettime(CLOCK_MONOTONIC, &time)) return 0;
    return (uint64_t)time.tv_sec * 1000000000 + time.tv_nsec;
}

typedef struct {
    unsigned callbacks;
    bool ok;
    char expected[32];
    char id[257];
    size_t length;
} reply;

static void echo(const latent_profile_invoke_result *result,
                 const latent_profile_client_failure *error, void *data) {
    reply *out = data;
    out->ok = ++out->callbacks == 1 && !error && result && result->value.has_success
        && equal(result->value.success.payload, "[{\"ok\":\"hello\"}]");
}
static void written(const latent_transaction_invoke_command_result *result,
                    const latent_transaction_client_failure *error, void *data) {
    reply *out = data;
    if (++out->callbacks != 1 || error || !result || result->value.replayed || !result->value.has_command) return;
    const latent_transaction_command_inspection *row = &result->value.command;
    out->ok = row->metadata_durable && row->application_state_committed
        && row->outcome == LATENT_TRANSACTION_COMMAND_OUTCOME_COMMITTED && row->has_commit
        && row->command_id.length && row->command_id.length < sizeof(out->id);
    if (out->ok) {
        out->length = row->command_id.length;
        memcpy(out->id, row->command_id.data, out->length);
    }
}
static void recovered(const latent_transaction_lookup_command_result *result,
                      const latent_transaction_client_failure *error, void *data) {
    reply *out = data;
    if (++out->callbacks != 1 || error || !result || !result->value.has_command) return;
    const latent_transaction_command_inspection *row = &result->value.command;
    out->ok = row->has_success && row->has_commit && row->command_id.length == out->length
        && !memcmp(row->command_id.data, out->id, out->length) && equal(row->success.payload, out->expected);
}
static void fresh(const latent_transaction_query_result *result,
                  const latent_transaction_client_failure *error, void *data) {
    reply *out = data;
    out->ok = ++out->callbacks == 1 && !error && result && result->value.has_view && result->value.view.version.length
        && result->value.has_invocation && result->value.invocation.has_success
        && equal(result->value.invocation.success.payload, out->expected);
}

static latent_profile_invoke_request request(const char *fn, const char *id) {
    bool is_echo = !strcmp(fn, "echo"), write = !strcmp(fn, "update");
    const char *body = is_echo ? "[\"hello\"]" : write ? "[1,false]" : "[]";
    return (latent_profile_invoke_request){
        .has_activation_id = true, .activation_id = text(id), .has_target = true, .target = {
            .tenant = TEXT("examples"), .function = text(fn), .has_route = true,
            .service = is_echo ? TEXT("examples/echo") : TEXT("examples/native-counter"),
            .contract = is_echo ? TEXT("examples:echo/api@0.1.0") : TEXT("examples:native-counter/api@1.0.0"),
            .route = is_echo ? TEXT("client-echo") : TEXT("native-counter"),
        },
        .payload = {(const uint8_t *)body, strlen(body)}, .media_type = TEXT("application/vnd.latent.wit-values.v1+json"),
        .has_budget = true, .budget = {
            .cpu_fuel = is_echo ? 1000000 : 100000000, .memory_bytes = is_echo ? 4194304 : 67108864,
            .state_read_bytes = is_echo ? 0 : 4194304, .state_write_bytes = write ? 2097152 : 0,
            .has_wall_time_limit_millis = true, .wall_time_limit_millis = 10000,
        },
    };
}

static bool wait_for(latent_transport *owner, latent_profile_call *call, reply *out) {
    if (!call) return false;
    const latent_profile_client_vtable *api = latent_transport_profile_vtable();
    uint64_t deadline = now() + UINT64_C(16000000000);
    while (!out->callbacks && now() < deadline) if (!latent_transport_poll(owner, 5)) break;
    if (!out->callbacks) api->cancel_local(call);
    api->release_call(call);
    return out->callbacks == 1 && out->ok;
}

static latent_profile_call *invoke(latent_transport *owner, const char *id, reply *out) {
    latent_profile_invoke_request arg = request("echo", id);
    return latent_transport_profile_vtable()->invoke(latent_transport_profile(owner), &arg, NULL, echo, out);
}

static bool run(latent_transport *owner, const char *publication, reply *all) {
    const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
    latent_transaction_client *client = latent_transport_transaction(owner);
    for (int i = 1; i <= 8; ++i) {
        reply *out = &all[4*(i-1)];
        uint64_t start = now();
        char id[64], key[32];
        snprintf(id, sizeof(id), "external-echo-%d", i);
        if (!wait_for(owner, invoke(owner, id, out), out)) return false;
        uint64_t t1 = now();
        snprintf(key, sizeof(key), "external-%d", i);
        snprintf(id, sizeof(id), "external-update-%d", i);
        latent_transaction_command_selector selector = {
            .has_namespace = true, .namespace = {TEXT("examples"), TEXT("transactional-aggregate"), TEXT("1")},
            .operation = TEXT("update"), .client_key = text(key),
        };
        latent_transaction_invoke_command_request write = {
            .has_profile = true, .profile = latent_transaction_current_profile(),
            .has_command = true, .command = selector, .input_format = TEXT("lsf-wit-values-v1"),
            .has_invocation = true, .invocation = request("update", id),
        };
        if (!wait_for(owner, api->invoke_command(client, &write, NULL, written, out+1), out+1)) return false;
        uint64_t t2 = now();
        snprintf(out[2].expected, sizeof(out[2].expected), "[{\"ok\":\"%d\"}]", i);
        out[2].length = out[1].length;
        memcpy(out[2].id, out[1].id, out[1].length);
        latent_transaction_lookup_command_request lookup = {
            .has_profile = true, .profile = write.profile, .has_command = true, .command = selector,
            .has_authorization_publication = true, .authorization_publication = {.id = text(publication), .tenant = TEXT("examples")},
        };
        if (!wait_for(owner, api->lookup_command(client, &lookup, NULL, recovered, out+2), out+2)) return false;
        uint64_t t3 = now();
        snprintf(id, sizeof(id), "external-query-%d", i);
        memcpy(out[3].expected, out[2].expected, sizeof(out[3].expected));
        latent_transaction_query_request query = {
            .has_profile = true, .profile = write.profile, .has_namespace = true, .namespace = selector.namespace,
            .has_invocation = true, .invocation = request("query", id),
        };
        if (!wait_for(owner, api->query(client, &query, NULL, fresh, out+3), out+3)) return false;
        printf("%" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 "\n", t1-start, t2-t1, t3-t2, now()-t3);
    }
    uint64_t start = now();
    latent_profile_call *a = invoke(owner, "external-echo-9", all+32);
    latent_profile_call *b = invoke(owner, "external-echo-10", all+33);
    bool first = wait_for(owner, a, all+32), second = wait_for(owner, b, all+33);
    printf("%" PRIu64 "\n", now()-start);
    return first && second;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    char endpoint[64];
    if (strlen(argv[1]) > 41) return 2;
    snprintf(endpoint, sizeof(endpoint), "http://%s", argv[1]);
    uint8_t token[256];
    size_t n = 0;
    int byte;
    while ((byte = getchar()) != EOF && byte != '\n') {
        if (byte < 33 || byte > 126 || n == sizeof(token)) return 2;
        token[n++] = (uint8_t)byte;
    }
    latent_transport_config settings = latent_transport_defaults();
    settings.endpoint = text(endpoint);
    settings.tenant = TEXT("examples");
    settings.bearer_token = (latent_bytes){token, n};
    settings.timeout_millis = 15000;
    latent_transport *owner = NULL;
    bool opened = n && byte == '\n' && latent_transport_create(&settings, &owner, NULL);
    while (n) ((volatile uint8_t *)token)[--n] = 0;
    if (!opened) return 1;
    reply all[34] = {0};
    bool ok = run(owner, argv[2], all);
    bool stopped = latent_transport_shutdown(owner, 2000);
    return latent_transport_destroy(owner) && stopped && ok ? 0 : 1;
}
