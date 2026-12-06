#include "request.h"
#include "message.h"

#include <ne_request.h>
#include <ne_session.h>
#include <stdio.h>
#include <string.h>

struct body {
    unsigned char data[16];
    size_t length;
};

static int receive_body(void *context, const char *data, size_t size) {
    struct body *body = context;
    if (size > sizeof(body->data) - body->length) return NE_ERROR;
    if (size) memcpy(body->data + body->length, data, size);
    body->length += size;
    return NE_OK;
}

bool outside_request(char mode, unsigned port, char *summary, size_t capacity) {
    static const char digits[] = "0123456789abcdef";
    const char payload[] = {0, MESSAGE_TAG, (char)0xff, '\r'};
    const bool post = mode == 'p' || mode == 'l';
    const char path[] = {'/', mode, 0};
    struct body body = {0};
    ne_session *session = ne_session_create("http", "127.0.0.1", port);
    ne_request *request = ne_request_create(session, post ? "POST" : "GET", path);
    if (post) {
        ne_set_request_flag(request, NE_REQFLAG_IDEMPOTENT, 0);
        ne_set_request_body_buffer(request, payload, sizeof(payload));
    }
    ne_add_response_body_reader(request, ne_accept_always, receive_body, &body);
    int result = ne_request_dispatch(request);
    const char *header = ne_get_response_header(request, "X-Neon-Response");
    int status = ne_get_status(request)->code;
    char hex[2 * sizeof(body.data) + 1];
    for (size_t i = 0; i < body.length; ++i) {
        hex[2 * i] = digits[body.data[i] >> 4];
        hex[2 * i + 1] = digits[body.data[i] & 15];
    }
    hex[2 * body.length] = 0;
    snprintf(summary, capacity, "%d/%d/%d/%s", result, status, header && !strcmp(header, "observed"), hex);
    ne_request_destroy(request);
    ne_session_destroy(session);
    return result == NE_OK;
}
