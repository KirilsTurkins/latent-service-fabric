/* Create the first draft under two explicit absence checks, or look it up. */
#include <latent/transaction_client.h>

#include <stdio.h>
#include <string.h>

#define TEXT(value) ((latent_string){value, sizeof(value) - 1u})
#define BYTES(value) ((latent_bytes){(const uint8_t *)value, sizeof(value) - 1u})

typedef struct observation {
    unsigned callbacks;
    const char *outcome;
    char command[257], attempt[257];
} observation;

static latent_string string(const char *text) {
    return (latent_string){text, strlen(text)};
}

static bool copy_id(char output[257], latent_string id) {
    if (!id.length || id.length > 256 || !id.data) return false;
    for (size_t i = 0; i < id.length; ++i) {
        if (id.data[i] < 33 || id.data[i] > 126) return false;
    }
    memcpy(output, id.data, id.length);
    output[id.length] = '\0';
    return true;
}

/* The callback owns the borrowed row. Copy only the two bounded identities. */
static void observe(observation *out, const latent_transaction_command_inspection *row) {
    if (++out->callbacks != 1 || !row || !row->metadata_durable
        || !copy_id(out->command, row->command_id) || !copy_id(out->attempt, row->attempt_id)) return;
    if (row->outcome == LATENT_TRANSACTION_COMMAND_OUTCOME_COMMITTED && row->application_state_committed
        && row->has_commit && row->commit.effect_ids_count == 2) out->outcome = "committed";
    if (row->outcome == LATENT_TRANSACTION_COMMAND_OUTCOME_REJECTED && !row->application_state_committed
        && !row->has_commit) out->outcome = "rejected";
}

static void invoked(const latent_transaction_invoke_command_result *result,
                    const latent_transaction_client_failure *failure, void *context) {
    observe(context, !failure && result && result->value.has_command ? &result->value.command : NULL);
}

static void looked_up(const latent_transaction_lookup_command_result *result,
                      const latent_transaction_client_failure *failure, void *context) {
    observe(context, !failure && result && result->value.has_command ? &result->value.command : NULL);
}

// lsf-example-begin: edit-order-draft
static latent_profile_call *submit_or_lookup(latent_transport *owner, char **args, observation *out) {
    const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
    latent_transaction_client *client = latent_transport_transaction(owner);
    latent_transaction_command_selector key = {
        .has_namespace = true, .namespace = {TEXT("examples"), TEXT("order-drafts-alice"), string(args[2])},
        .operation = TEXT("edit"), .has_entity = true, .entity = TEXT("alice"), .client_key = string(args[4]),
    };
    if (strcmp(args[5], "--lookup") == 0) {
        latent_transaction_lookup_command_request request = {
            .has_profile = true, .profile = latent_transaction_current_profile(),
            .has_command = true, .command = key,
            .has_authorization_publication = true,
            .authorization_publication = {.id = string(args[6]), .tenant = TEXT("examples")},
        };
        return api->lookup_command(client, &request, NULL, looked_up, out);
    }

    char service[256], body[128];
    int length = snprintf(service, sizeof(service), "examples/%s", args[3]);
    if (length < 0 || (size_t)length >= sizeof(service)) return NULL;
    length = snprintf(body, sizeof(body),
        "[{\"draft-id\":\"alice\",\"expected-revision\":\"0\",\"units\":%s,\"reject\":%s}]",
        args[6], strcmp(args[5], "--reject") == 0 ? "true" : "false");
    if (length < 0 || (size_t)length >= sizeof(body)) return NULL;
    latent_transaction_expected_version expected[] = {
        {.key = BYTES("drafts/alice/draft"), .has_absent = true, .absent = true},
        {.key = BYTES("drafts/alice/summary"), .has_absent = true, .absent = true},
    };
    latent_transaction_invoke_command_request request = {
        .has_profile = true, .profile = latent_transaction_current_profile(),
        .has_command = true, .command = key, .input_format = TEXT("lsf-wit-values-v1"),
        .expected_versions = expected, .expected_versions_count = 2,
        .has_invocation = true, .invocation = {
            .has_activation_id = true, .activation_id = key.client_key,
            .has_target = true, .target = {
                .tenant = TEXT("examples"), .service = string(service), .contract = TEXT("examples:order-draft/api@1.0.0"),
                .function = TEXT("edit"), .has_route = true, .route = string(args[3]),
            },
            .payload = {(const uint8_t *)body, (size_t)length},
            .media_type = TEXT("application/vnd.latent.wit-values.v1+json"),
            .has_budget = true, .budget = {
                .cpu_fuel = 1000000000, .memory_bytes = 67108864,
                .state_read_bytes = 4194304, .state_write_bytes = 2097152, .effect_count = 2,
                .has_wall_time_limit_millis = true, .wall_time_limit_millis = 10000,
            },
        },
    };
    return api->invoke_command(client, &request, NULL, invoked, out);
}
// lsf-example-end: edit-order-draft

static bool valid(char **args) {
    const char prefix[] = "http://127.0.0.1:";
    if (strncmp(args[1], prefix, sizeof(prefix) - 1u) != 0) return false;
    const char *port = args[1] + sizeof(prefix) - 1u;
    if (!*port || *port == '0' || strlen(port) > 5 || strspn(port, "0123456789") != strlen(port)) return false;
    const char *key = args[4], *value = args[6];
    if (*key < 'a' || *key > 'z' || strlen(key) > 63 ||
        strspn(key, "abcdefghijklmnopqrstuvwxyz0123456789-") != strlen(key)) return false;
    if (!strcmp(args[5], "--lookup")) return *value != '\0';
    if (strcmp(args[5], "--create") && strcmp(args[5], "--reject")) return false;
    return !strcmp(value, "10000") || (value[0] && strlen(value) <= 4 && (value[0] != '0' || !value[1])
        && strspn(value, "0123456789") == strlen(value));
}

static latent_transport *connect_client(const char *endpoint) {
    uint8_t token[8192];
    size_t length = 0;
    int byte;
    while ((byte = getchar()) != EOF && byte != '\n') {
        if (byte < 33 || byte > 126 || length == sizeof(token)) break;
        token[length++] = (uint8_t)byte;
    }
    latent_transport_config settings = latent_transport_defaults();
    settings.endpoint = string(endpoint);
    settings.tenant = TEXT("examples");
    settings.bearer_token = (latent_bytes){token, length};
    settings.timeout_millis = 15000;
    latent_transport *owner = NULL;
    bool opened = length && byte == '\n' && latent_transport_create(&settings, &owner, NULL);
    while (length) ((volatile uint8_t *)token)[--length] = 0;
    return opened ? owner : NULL;
}

int main(int argc, char **argv) {
    if (argc != 7 || !valid(argv)) {
        fputs("Usage: order-draft-edit ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)\n", stderr);
        return 2;
    }
    latent_transport *owner = connect_client(argv[1]);
    observation out = {0};
    bool stopped = false;
    if (owner) {
        latent_profile_call *call = submit_or_lookup(owner, argv, &out);
        if (call) {
            const latent_transaction_client_vtable *api = latent_transport_transaction_vtable();
            for (unsigned poll = 0; !out.callbacks && poll < 1600; ++poll) {
                if (!latent_transport_poll(owner, 10)) break;
            }
            if (!out.callbacks) api->cancel_local(call);
            api->release_call(call);
        }
        stopped = latent_transport_shutdown(owner, 2000);
        stopped = latent_transport_destroy(owner) && stopped;
    }
    if (!stopped || out.callbacks != 1 || !out.outcome) {
        fputs("No confirmed result. Keep the original key and input. Use --lookup before any further edit.\n", stderr);
        return 1;
    }
    printf("%s %s %s\n", out.outcome, out.command, out.attempt);
    return 0;
}
