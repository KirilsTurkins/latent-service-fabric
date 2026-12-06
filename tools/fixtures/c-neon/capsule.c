#include "probe.h"
#include "request.h"
#include <string.h>

bool exports_examples_greeting_api_greet(probe_string_t *input, probe_string_t *value, probe_string_t *error) {
    char mode = input->len ? (char)input->ptr[0] : 0;
    unsigned port = 0;
    bool valid = mode && strchr("gpenlbtak", mode) && input->len >= 2 && input->len <= 6;
    for (size_t i = 1; valid && i < input->len; ++i) {
        unsigned digit = input->ptr[i];
        valid = digit >= '0' && digit <= '9';
        if (valid) port = 10 * port + digit - '0';
    }
    probe_string_free(input);
    if (!valid || !port || port > 65535) {
        probe_string_dup(error, "invalid-request");
        return false;
    }
    char summary[64];
    bool ok = outside_request(mode, port, summary, sizeof(summary));
    probe_string_dup(ok ? value : error, summary);
    return ok;
}
