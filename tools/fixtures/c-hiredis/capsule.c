#include "probe.h"
#include "outside.h"
#include <stdbool.h>
#include <stdio.h>

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value, probe_string_t *error) {
    unsigned port = 0;
    bool mutate = input->len > 0 && input->ptr[0] == 's';
    bool valid = input->len >= 2 && input->len <= 6 && (mutate || input->ptr[0] == 'e');
    for (size_t i = 1; valid && i < input->len; ++i) {
        unsigned ch = input->ptr[i];
        if (ch < '0' || ch > '9') {
            valid = false;
        } else {
            port = 10 * port + ch - '0';
        }
    }
    probe_string_free(input);
    if (!valid || !port || port > 65535) {
        probe_string_dup(error, "invalid-port");
        return false;
    }
    struct outside_reply reply = outside_redis("127.0.0.1", (int)port, mutate);
    char summary[32];
    snprintf(summary, sizeof(summary), "%s-%d", reply.stage, reply.detail);
    probe_string_dup(reply.ok ? value : error, summary);
    return reply.ok;
}
